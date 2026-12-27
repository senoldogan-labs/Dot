import DotEngine
import SwiftUI

/// The words of a stage of Dot's work, as the web's Speed page names them.
func speedStageWords(_ stage: String) -> String {
    switch stage {
    case "start": String(localized: "Start of a task", comment: "Speed: the stage from a message to the first step")
    case "start_read": String(localized: "Reads at the start", comment: "Speed: what a task reads before its first step")
    case "gap": String(localized: "Between steps", comment: "Speed: the time between two steps")
    case "gap_daemon": String(localized: "Dot's own work between steps", comment: "Speed: the daemon's share of the time between steps")
    case "model": String(localized: "Model answers", comment: "Speed: the model's answer to a step")
    case "first_token": String(localized: "First word of an answer", comment: "Speed: the time to a model's first token")
    case "tool": String(localized: "Actions", comment: "Speed: the tools a step ran")
    default: stage
    }
}

/// A row of Speed by the name the owner knows (pure, item 3967): the Mac names a model's row by its reference and what
/// the call was for ("claude_code:sonnet · step"); the steps of a task go without saying.
func speedRowName(_ name: String, label: (String) -> String) -> String {
    let parts: [String] = name.components(separatedBy: " · ")
    guard let first = parts.first, first.contains(":") else { return name }
    return ([label(first)] + parts.dropFirst().filter { $0 != "step" }).joined(separator: " · ")
}

/// Settings › Maintenance › Speed (item 2214): how long each stage of
/// Dot's work took over the last day or week, read from the run history (median, 95th percentile, and how many took
/// over three seconds); and Day by day (item 2305), each day's numbers of the last 14 days (`DailySections`). Read
/// only; read when the page opens, on pull to refresh and when the window changes.
struct SpeedPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var window: String = "24h"
    @State private var state: Loadable<SpeedTable> = .loading
    @State private var daily: Loadable<DailyView> = .loading
    /// Which load's answer may land: only the newest asked for (item 3995), so a window switched away from, or an
    /// older pull, cannot put its figures under the window now chosen.
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Speed", comment: "Settings: how long Dot's work takes (item 2214)")) {
            Picker(String(localized: "Window", comment: "Speed: the time window"), selection: $window) {
                Text(String(localized: "Last day", comment: "Speed: the last 24 hours")).tag("24h")
                Text(String(localized: "Last week", comment: "Speed: the last 7 days")).tag("7d")
                Text(String(localized: "Day by day", comment: "Speed: each day's numbers of the last 14 days (item 2305)")).tag("days")
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("speed.window")
            if window == "days" {
                LoadedPage(state: daily, retry: { Task { await load() } }) { view in DailySections(view: view) }
            } else {
                stages
            }
        }
        .task(id: window) { await load() }
        .pullsToRefresh { await load() }
    }

    @ViewBuilder private var stages: some View {
        LoadedPage(state: state, retry: { Task { await load() } }) { table in
            let stages: [String] = table.rows.reduce(into: [String]()) { if !$0.contains($1.stage) { $0.append($1.stage) } }
            if table.rows.isEmpty {
                ListRow(
                    systemImage: "clock", title: String(localized: "Nothing measured", comment: "Speed: no runs in the window"),
                    description: String(localized: "No task ran in this window.", comment: "Speed: why the table is empty"), accessory: .none)
            }
            ForEach(stages, id: \.self) { stage in
                GroupedSection(header: speedStageWords(stage), footer: nil) {
                    ForEach(table.rows.filter { $0.stage == stage }) { row in
                        ListRow(systemImage: nil, title: row.name.isEmpty ? speedStageWords(stage) : speedRowName(row.name, label: model.modelLabel), description: speedWords(row), accessory: .detail(seconds(row.p50)))
                    }
                }
            }
            Text(String(localized: "From \(table.runs) tasks. The figure on the right is the median.", comment: "Speed: footnote; the argument is how many tasks were read"))
                .textRole(.footnote).foregroundStyle(Tone.tertiary)
        }
    }

    private func seconds(_ value: Double) -> String {
        let figure: String = value.formatted(.number.precision(.fractionLength(1)))
        return String(localized: "\(figure) s", comment: "Speed: a time in seconds, short; the argument is the number")
    }

    private func speedWords(_ row: SpeedRow) -> String {
        String(
            localized: "\(row.n) times · nearly all within \(seconds(row.p95)) · \(row.over3s) over 3 s",
            comment: "Speed: a row's figures; the arguments are the count, the 95th percentile and how many took over 3 seconds")
    }

    private func load() async {
        let asked: String = window
        if asked == "days" {
            guard let fresh: Loadable<DailyView> = await $reads.newest({
                await model.read { api throws(DaemonRequestError) in try await api.daily(days: dailyDays) }
            }) else { return }
            daily = fresh
        } else {
            guard let fresh: Loadable<SpeedTable> = await $reads.newest({
                await model.read { api throws(DaemonRequestError) in try await api.speed(window: asked) }
            }) else { return }
            state = fresh
        }
    }
}

/// Day by day (item 2305), as the web's Speed page draws it: a section a group, a row a number with its words, today's
/// value and its change since yesterday in words, in the gain's or the loss's colour, and a bar a day, today's last in
/// the accent. The lines and their rules are DotEngine's `DailyNumbers`, the same as the web's `dailyrules.js`.
struct DailySections: View {
    let view: DailyView

    var body: some View {
        let counted: Bool = view.rows.contains { $0.name == "runs" && $0.dim.isEmpty && $0.day != view.today }
        if !counted {
            Text(String(localized: "No whole day has been counted yet: Dot counts each day once it is over, and today's so far is below.", comment: "Speed › Day by day: before the first night"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
        }
        ForEach(DailyGroup.allCases, id: \.self) { group in
            GroupedSection(header: dailyGroupWords(group), footer: nil) {
                ForEach(dailyLines.filter { $0.group == group }) { line in
                    DailyLineRow(line: line, series: dailySeries(view, line))
                }
            }
        }
        Text(String(localized: "One bar a day for the last \(view.days.count) days; today's, on the right, is counted so far.", comment: "Speed › Day by day: footnote; the argument is how many days"))
            .textRole(.footnote).foregroundStyle(Tone.tertiary)
    }
}

/// One number of Day by day: its words, today's value and its change, and the bars.
struct DailyLineRow: View {
    let line: DailyLine
    let series: [Double?]

    var body: some View {
        let change: DailyChange = dailyChange(series, lowerIsBetter: line.lowerIsBetter)
        let said: (text: String, tone: Color)? = dailyChangeWords(line, change)
        HStack(alignment: .center, spacing: Space.m) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(dailyLineWords(line)).textRole(.label).foregroundStyle(Tone.secondary)
                HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                    Text(verbatim: change.now.map { dailyFigure(line.unit, $0) } ?? "–").textRole(.headline).monospacedDigit()
                    if let said { Text(said.text).textRole(.caption).foregroundStyle(said.tone) }
                }
            }
            Spacer(minLength: Space.xs)
            DailyBars(heights: dailyBars(series))
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.s)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("speed.daily.\(line.id)")
    }
}

/// A bar a day, today's last in the accent; a day with nothing a short mark.
struct DailyBars: View {
    let heights: [Double?]
    private let tall: CGFloat = 28

    var body: some View {
        HStack(alignment: .bottom, spacing: 2.5) {
            ForEach(Array(heights.enumerated()), id: \.offset) { index, share in
                RoundedRectangle(cornerRadius: 1.5)
                    .fill(share == nil ? Tone.separator : index == heights.count - 1 ? ChartPalette.color(0) : Tone.tertiary.opacity(0.45))
                    .frame(width: 6, height: share.map { Swift.max(2, CGFloat($0) * tall) } ?? 2)
            }
        }
        .frame(height: tall, alignment: .bottom)
        .accessibilityHidden(true)
    }
}

func dailyGroupWords(_ group: DailyGroup) -> String {
    switch group {
    case .faster: String(localized: "Faster", comment: "Speed › Day by day: the group of how fast Dot answers")
    case .smarter: String(localized: "Smarter", comment: "Speed › Day by day: the group of how well tasks end")
    case .smoother: String(localized: "Smoother", comment: "Speed › Day by day: the group of stalls and failed steps")
    case .cheaper: String(localized: "Cheaper", comment: "Speed › Day by day: the group of how much model use a task takes")
    }
}

func dailyLineWords(_ line: DailyLine) -> String {
    switch line.id {
    case "firstText": String(localized: "Until you see Dot's first words", comment: "Speed › Day by day: from a message to the first words of the task's own")
    case "firstToken": String(localized: "Until a model writes its first word", comment: "Speed › Day by day: a model's first token, median")
    case "runDone": String(localized: "A chat task, from your message to its end", comment: "Speed › Day by day: how long a chat's task took, median")
    case "gap": String(localized: "Dot's own wait between two steps (the slowest 1 in 20)", comment: "Speed › Day by day: Dot's gap between steps, 95th percentile")
    case "ready": String(localized: "Dot's start, until it answers", comment: "Speed › Day by day: the longest start of the day")
    case "achieved": String(localized: "Tasks the check found done", comment: "Speed › Day by day: the share of goal checks that said achieved")
    case "stopped": String(localized: "Tasks you stopped", comment: "Speed › Day by day: tasks the owner stopped")
    case "retries": String(localized: "Messages you sent again (Retry)", comment: "Speed › Day by day: retries")
    case "steers": String(localized: "Times you stepped in while a task worked", comment: "Speed › Day by day: the owner's messages to a task at work")
    case "questions": String(localized: "Questions tasks left you", comment: "Speed › Day by day: questions tasks asked the owner")
    case "stalls": String(localized: "Times a task went round in circles", comment: "Speed › Day by day: the watchdog's warnings")
    case "toolErrors": String(localized: "Steps that failed", comment: "Speed › Day by day: the share of tool calls that failed")
    case "perDone": String(localized: "Model use per finished task", comment: "Speed › Day by day: tokens per finished task")
    case "cache": String(localized: "Share the model reused from its earlier reading", comment: "Speed › Day by day: the share of a step's input the provider's cache served")
    default: line.id
    }
}

/// A value as the page writes it: seconds with one decimal under a minute and minutes above, a share in whole percent,
/// a count as it is, an amount in thousands or millions; as the web's `formatValue`.
func dailyFigure(_ unit: DailyUnit, _ value: Double) -> String {
    let figure: (Double, Int) -> String = { number, digits in number.formatted(.number.precision(.fractionLength(0...digits))) }
    switch unit {
    case .seconds:
        return value < 60
            ? String(localized: "\(figure(value, 1)) s", comment: "Speed › Day by day: seconds; the argument is the figure")
            : String(localized: "\(figure(value / 60, 1)) min", comment: "Speed › Day by day: minutes; the argument is the figure")
    case .share, .rate:
        return value.formatted(.percent.precision(.fractionLength(0)))
    case .amount:
        if value >= 1e6 { return String(localized: "\(figure(value / 1e6, 1)) M", comment: "Speed › Day by day: millions; the argument is the figure") }
        return value >= 1e3 ? String(localized: "\(figure(value / 1e3, 0)) k", comment: "Speed › Day by day: thousands; the argument is the figure") : figure(value, 0)
    case .count:
        return figure(value, 0)
    }
}

/// How far a line moved, with no sign: a share in percentage points, else as its value is written; nil when it is too
/// little to show (it would read 0).
func dailyMove(_ unit: DailyUnit, _ delta: Double) -> String? {
    let size: Double = abs(delta)
    let points: (Double) -> String = { value in
        String(localized: "\(Int((value * 100).rounded())) points", comment: "Speed › Day by day: percentage points; the argument is how many")
    }
    let written: String = unit == .share || unit == .rate ? points(size) : dailyFigure(unit, size)
    let none: String = unit == .share || unit == .rate ? points(0) : dailyFigure(unit, 0)
    return written == none ? nil : written
}

/// Today's change since yesterday in words, in the gain's colour when it is better and the loss's when it is worse.
func dailyChangeWords(_ line: DailyLine, _ change: DailyChange) -> (text: String, tone: Color)? {
    guard change.now != nil else { return (String(localized: "Nothing yet today", comment: "Speed › Day by day: no sample today"), Tone.tertiary) }
    guard let delta = change.delta, let verdict = change.verdict else { return nil }
    guard verdict != .same, let amount = dailyMove(line.unit, delta) else {
        return (String(localized: "Same as yesterday", comment: "Speed › Day by day: no change since yesterday"), Tone.tertiary)
    }
    let text: String = delta < 0
        ? String(localized: "\(amount) less than yesterday", comment: "Speed › Day by day: the argument is how much less")
        : String(localized: "\(amount) more than yesterday", comment: "Speed › Day by day: the argument is how much more")
    return (text, verdict == .better ? ChartPalette.gain.color : ChartPalette.loss.color)
}

/// Settings › Maintenance › Open source licences (item 2214), the phone's side of the web's page: the tools Dot uses on
/// the Mac and the Python packages beside the daemon, each with its licence, and what makes Dot's voices on this iPhone
/// (item 4311) and its icons (item 4361); a row opens its page. Read only, read once.
struct LicencesPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.openURL) private var openURL: OpenURLAction
    @State private var state: Loadable<LicencesView> = .loading
    /// Which load's answer may land: only the newest asked for (item 3995).
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Open source licences", comment: "Settings: the licences of what Dot uses (item 2214)")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { view in
                GroupedSection(header: String(localized: "Programs", comment: "Licences section: the programs Dot uses"), footer: nil) {
                    ForEach(view.tools) { tool in row(tool.name, detail: tool.licence, description: tool.does, url: tool.url) }
                }
                GroupedSection(header: String(localized: "Python packages", comment: "Licences section: the daemon's packages"), footer: nil) {
                    ForEach(view.packages) { package in row("\(package.name) \(package.version)", detail: package.licence, description: nil, url: package.url) }
                }
                GroupedSection(header: String(localized: "Voices on this iPhone", comment: "Licences section: whose work Dot's own Turkish voices are"), footer: nil) {
                    row("Pocket TTS Turkish, wite-tech", detail: "CC BY 4.0", description: "Ela, Defne, Lale, Mert, Kaan", url: "https://huggingface.co/wite-tech/pocket-tts-turkish")
                    row("Pocket TTS, Kyutai", detail: "CC BY 4.0", description: nil, url: "https://huggingface.co/kyutai/pocket-tts")
                    row("EMA Lightning", detail: "Apache-2.0", description: "Ema", url: "https://huggingface.co/canberkkkkkk/ema-lightning")
                    row("xn-ptts, Gradium", detail: "MIT, Apache-2.0", description: nil, url: "https://github.com/gradium-ai/xn-ptts")
                }
                GroupedSection(header: String(localized: "Icons on this iPhone", comment: "Licences section: whose work the app's icons are drawn from"), footer: nil) {
                    row("Lucide", detail: "ISC", description: nil, url: "https://lucide.dev/license")
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    @ViewBuilder private func row(_ title: String, detail: String, description: String?, url: String) -> some View {
        if let link = URL(string: url), link.scheme == "https" {
            Button { openURL(link) } label: {
                ListRow(systemImage: nil, title: title, description: description, accessory: .detailAndChevron(detail))
            }
            .buttonStyle(RowPressStyle())
        } else {
            ListRow(systemImage: nil, title: title, description: description, accessory: .detail(detail))
        }
    }

    private func load() async {
        guard let fresh: Loadable<LicencesView> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.licences() }
        }) else { return }
        state = fresh
    }
}
