import Darwin
import DotEngine
import QuartzCore
import SwiftUI
import os

/// Debug builds: the open and typing checks of a big chat (`UITests/ChatUITests+Open.swift`, `scripts/open_check.sh`).
///
/// - The open meter (`-DotNextOpenMeter N`, with a chat fixture): the chat is pushed over a root N times. From each push a
///   probe asks the main thread every 4 ms and times how long it waits; the chat is settled once it drew rows and the main
///   thread stayed free for half a second. One line per open goes to `Library/Caches/dotnext-open.txt`: when the main
///   thread was last busy for more than a frame (`settled_ms`), when the screen first drew rows and when it last drew (the
///   follow's passes at the end come on a timer), the main thread's blocked time and its longest wait, how often the chat
///   screen's body ran, how many blocks it drew and how many row views were made, and the app's memory footprint.
/// - The typing meter (`-DotNextTypeMeter 1`): each change of the composer's words is timed to the next frame the display
///   draws, and the frame meter runs while the owner types; a pause of a second and a half writes a "typing" line to
///   `Library/Caches/dotnext-frames.txt`: the keys, their latency's median, 95th percentile and longest, how many took
///   longer than a frame, and the frames' hitches.
@MainActor
final class OpenMeter {
    static let shared: OpenMeter = OpenMeter()

    private var began: CFTimeInterval = 0
    private var lastBusy: CFTimeInterval = 0
    private var lastRender: CFTimeInterval = 0
    private var firstRows: CFTimeInterval = 0
    private var blocked: Double = 0
    private var longest: Double = 0
    private var renders: Int = 0
    private var rowsMade: Int = 0
    private var blocks: Int = 0
    private var probe: Task<Void, Never>?
    private(set) var measuring: Bool = false

    /// How many opens to measure (`-DotNextOpenMeter N`); 0 when off.
    static var rounds: Int {
        #if DEBUG
            UserDefaults.standard.integer(forKey: "DotNextOpenMeter")
        #else
            0
        #endif
    }

    func begin() {
        began = CACurrentMediaTime()
        lastBusy = began
        lastRender = began
        firstRows = 0
        blocked = 0
        longest = 0
        renders = 0
        rowsMade = 0
        blocks = 0
        measuring = true
        probe = Task.detached { [weak self] in
            while !Task.isCancelled {
                let asked: CFTimeInterval = CACurrentMediaTime()
                await MainActor.run { self?.waited(since: asked) }
                try? await Task.sleep(for: .milliseconds(4))
            }
        }
    }

    /// A row of the transcript was made (its view built): a lazy stack makes those that come into sight.
    func rowMade() {
        guard measuring else { return }
        rowsMade += 1
    }

    /// The chat screen's body ran, drawing `rows` blocks.
    func rendered(rows: Int) {
        guard measuring else { return }
        blocks = rows
        renders += 1
        lastRender = CACurrentMediaTime()
        if rows > 0, firstRows == 0 { firstRows = lastRender }
    }

    private func waited(since asked: CFTimeInterval) {
        let now: CFTimeInterval = CACurrentMediaTime()
        let wait: Double = now - asked
        longest = max(longest, wait)
        if wait > 1.0 / 60.0 {
            blocked += wait
            lastBusy = now
        }
    }

    /// Waits until the chat drew rows and the main thread stayed free for half a second (at most 20 s), and gives the
    /// open's line.
    func settled(round: Int) async -> String {
        let deadline: CFTimeInterval = began + 20
        while CACurrentMediaTime() < deadline {
            try? await Task.sleep(for: .milliseconds(50))
            let quiet: CFTimeInterval = CACurrentMediaTime() - max(lastBusy, lastRender)
            if firstRows > 0, quiet >= 0.5 { break }
        }
        probe?.cancel()
        probe = nil
        measuring = false
        let settled: Double = (max(lastBusy, firstRows) - began) * 1000
        let rows: Double = firstRows > 0 ? (firstRows - began) * 1000 : -1
        return String(
            format: "open round=%d settled_ms=%.0f first_rows_ms=%.0f last_render_ms=%.0f blocked_ms=%.0f longest_wait_ms=%.0f renders=%d blocks=%d rows_made=%d memory_mb=%.1f\n",
            round, settled, rows, (lastRender - began) * 1000, blocked * 1000, longest * 1000, renders, blocks, rowsMade, footprintMegabytes())
    }

    static func write(_ line: String, to name: String) {
        let file: URL = URL.cachesDirectory.appending(path: name)
        if let handle = try? FileHandle(forWritingTo: file) {
            handle.seekToEndOfFile()
            handle.write(Data(line.utf8))
            try? handle.close()
        } else {
            try? Data(line.utf8).write(to: file)
        }
    }
}

/// The app's memory footprint in megabytes, as Xcode's gauge and the system's limit count it (`phys_footprint`).
func footprintMegabytes() -> Double {
    var info: task_vm_info_data_t = task_vm_info_data_t()
    var count: mach_msg_type_number_t = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let result: kern_return_t = withUnsafeMutablePointer(to: &info) { pointer in
        pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
    }
    guard result == KERN_SUCCESS else { return -1 }
    return Double(info.phys_footprint) / 1_048_576
}

/// How long ago the app's process started, in seconds (the kernel's start time of the process); `nil`, with a line in the
/// log, if the kernel refuses to say.
func processAge() -> Double? {
    var info: kinfo_proc = kinfo_proc()
    var size: Int = MemoryLayout<kinfo_proc>.stride
    var name: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()]
    guard sysctl(&name, 4, &info, &size, nil, 0) == 0 else {
        let code: Int32 = errno
        Logger(subsystem: "dev.dotagent.phone.next", category: "perf").error("the process's start time was not read, errno \(code)")
        return nil
    }
    let start: timeval = info.kp_proc.p_un.__p_starttime
    return Date().timeIntervalSince1970 - (Double(start.tv_sec) + Double(start.tv_usec) / 1_000_000)
}

/// The typing meter (`-DotNextTypeMeter 1`, see `OpenMeter`).
@MainActor
final class TypeMeter: NSObject {
    static let shared: TypeMeter = TypeMeter()
    static let frames: FrameMeter = FrameMeter()

    /// When each change not yet drawn was made.
    private var keyed: [CFTimeInterval] = []
    private var latencies: [Double] = []
    private var link: CADisplayLink?
    private var flush: Task<Void, Never>?

    static var enabled: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "DotNextTypeMeter")
        #else
            false
        #endif
    }

    /// `binding` with each change of its words timed, when the meter is on; `binding` itself otherwise.
    static func metered(_ binding: Binding<String>) -> Binding<String> {
        guard enabled else { return binding }
        return Binding(
            get: { binding.wrappedValue },
            set: { words in
                shared.key()
                binding.wrappedValue = words
            })
    }

    private func key() {
        if link == nil {
            latencies = []
            Self.frames.start()
            let made: CADisplayLink = CADisplayLink(target: self, selector: #selector(frame(_:)))
            made.add(to: .main, forMode: .common)
            link = made
        }
        keyed.append(CACurrentMediaTime())
        flush?.cancel()
        flush = Task { @MainActor in
            do { try await Task.sleep(for: .milliseconds(1500)) } catch { return }
            self.write()
        }
    }

    @objc private func frame(_ link: CADisplayLink) {
        let now: CFTimeInterval = CACurrentMediaTime()
        latencies += keyed.map { now - $0 }
        keyed = []
    }

    /// The sample's line, and its end: the frame meter the keys started stops whichever way the sample ended, even when no
    /// display frame came to time them (issue 1868: a suspended display left it, and its probe, running for good).
    func write() {
        link?.invalidate()
        link = nil
        Self.frames.stop(label: "typing")
        let sorted: [Double] = latencies.sorted()
        guard !sorted.isEmpty else { return }
        let at: (Double) -> Double = { sorted[min(sorted.count - 1, Int(Double(sorted.count) * $0))] * 1000 }
        let line: String = String(
            format: "typing keys=%d latency_ms_p50=%.1f p95=%.1f max=%.1f over16ms=%d memory_mb=%.1f\n", sorted.count, at(0.5), at(0.95),
            (sorted.last ?? 0) * 1000, sorted.filter { $0 > 1.0 / 60.0 }.count, footprintMegabytes())
        OpenMeter.write(line, to: "dotnext-frames.txt")
    }
}

#if DEBUG
    /// The open check's root (`-DotNextOpenMeter N`): two seconds after launch, the chat is pushed, measured until it
    /// settles, and popped, N times; then "done" ends the file.
    struct OpenMeterRoot<Content: View>: View {
        let rounds: Int
        let content: () -> Content
        @State private var shown: Bool = false
        /// The opens' lines once every round was measured, shown to the UI test.
        @State private var lines: String?

        init(rounds: Int, @ViewBuilder content: @escaping () -> Content) {
            self.rounds = rounds
            self.content = content
        }

        var body: some View {
            NavigationStack {
                VStack {
                    Text(verbatim: "Fixture home")
                    if let lines { Text(verbatim: lines).font(.system(size: 1)).opacity(0.01).accessibilityIdentifier("debug.opens") }
                }
                .navigationDestination(isPresented: $shown) { content() }
            }
            .task {
                // The launch to the root's first frame, which the warm-up (item 2637) must not delay.
                if let age: Double = processAge() { OpenMeter.write(String(format: "launch first_frame_ms=%.0f\n", age * 1000), to: "dotnext-open.txt") }
                try? await Task.sleep(for: .seconds(2))
                // The owner's first tap comes after the warm-up of the chat screen (item 2637), which takes about a second.
                while ChatWarmUp.state != .done {
                    do { try await Task.sleep(for: .milliseconds(50)) } catch { return }
                }
                var measured: [String] = []
                for round in 1...max(rounds, 1) {
                    OpenMeter.shared.begin()
                    shown = true
                    let line: String = await OpenMeter.shared.settled(round: round)
                    OpenMeter.write(line, to: "dotnext-open.txt")
                    measured.append(line.trimmingCharacters(in: .newlines))
                    shown = false
                    try? await Task.sleep(for: .milliseconds(1500))
                }
                OpenMeter.write("done\n", to: "dotnext-open.txt")
                lines = measured.joined(separator: "\n")
            }
        }
    }
#endif
