import Foundation

// Where in the code the app stood as it hung (item 4486), read from the call stacks that iOS's MetricKit gives with a hang of
// a second or more. Numbers alone: how far into which binary, which only that build's own symbols turn into a name. Pure.

/// A call on the way down to where the thread stood: how far into the code of `binary`, and how many of the hang's samples found
/// the thread in it.
public struct HangPlace: Codable, Sendable, Equatable {
    public let binary: String
    public let at: Int
    public let samples: Int

    public init(binary: String, at: Int, samples: Int) {
        self.binary = binary
        self.at = at
        self.samples = samples
    }
}

/// The way most of a hang's samples went, the outermost call first: those in the `app`'s own binary, and the last `ends` in
/// whatever binary they are. At most `most`, the innermost kept; none for call stacks that cannot be read.
public func hangPlaces(in callStacks: Data, app: String, ends: Int = 12, most: Int = 60) -> [HangPlace] {
    let objects: [JSONObject] = jsonObjects(callStacks)
    var inside: [[Int]] = Array(repeating: [], count: objects.count)
    for (index, object) in objects.enumerated() {
        if let outer: Int = object.outer { inside[outer].append(index) }
    }
    func isCall(_ index: Int) -> Bool { objects[index].values["binaryName"] != nil }
    func samples(_ index: Int) -> Int { inside[index].reduce(0) { $0 + objects[$1].number("sampleCount") } }
    let threads: [Int] = objects.indices.filter { !isCall($0) && inside[$0].contains(where: isCall) }
    // The thread that hung; what the others did says nothing of it. Where none is marked, the one found most often.
    guard var here: Int = threads.first(where: { objects[$0].values["threadAttributed"] == "true" }) ?? threads.max(by: { samples($0) < samples($1) })
    else { return [] }
    var way: [HangPlace] = []
    while let next: Int = inside[here].max(by: { objects[$0].number("sampleCount") < objects[$1].number("sampleCount") }) {
        here = next
        way.append(
            HangPlace(
                binary: String((objects[here].values["binaryName"] ?? "").prefix(80)), at: placeInBinary(of: objects[here]),
                samples: objects[here].number("sampleCount")))
    }
    let told: [HangPlace] = way.enumerated().filter { $0.offset >= way.count - ends || $0.element.binary == app }.map(\.element)
    return Array(told.suffix(most))
}

/// How far into its binary a call is. What a report names the offset is, in those of real phones, where the binary was loaded.
private func placeInBinary(of call: JSONObject) -> Int {
    let offset: Int = call.number("offsetIntoBinaryTextSegment")
    let address: Int = call.number("address")
    // No binary is four gigabytes long, and none is loaded below that.
    return offset >= 1 << 32 && address >= offset ? address - offset : offset
}

/// An object of a JSON text: the plain values right in it, and the object around it.
private struct JSONObject {
    let outer: Int?
    var values: [String: String] = [:]

    func number(_ name: String) -> Int { values[name].flatMap { Int($0) } ?? 0 }
}

/// The objects of `json`, each after the one around it; none when it ends inside one. Read without a call for each level: the
/// system's readers give up past 512 of them, and every call of a call stack takes two.
private func jsonObjects(_ json: Data) -> [JSONObject] {
    let text: [UInt8] = Array(json)
    var objects: [JSONObject] = []
    var open: [Int] = []
    var name: String?
    var index: Int = 0
    func take(_ value: String) {
        if let name, let object: Int = open.last { objects[object].values[name] = value }
        name = nil
    }
    while index < text.count {
        let start: Int = index
        index += 1
        switch text[start] {
        case UInt8(ascii: "{"):
            objects.append(JSONObject(outer: open.last))
            open.append(objects.count - 1)
            name = nil
        case UInt8(ascii: "}"):
            guard open.popLast() != nil else { return [] }
            name = nil
        case UInt8(ascii: "\""):
            while index < text.count, text[index] != UInt8(ascii: "\"") { index += text[index] == UInt8(ascii: "\\") ? 2 : 1 }
            guard index < text.count else { return [] }
            let word: String = String(decoding: text[(start + 1)..<index], as: UTF8.self)
            index += 1
            if name == nil { name = word } else { take(word) }
        case UInt8(ascii: "-"), UInt8(ascii: "0")...UInt8(ascii: "9"), UInt8(ascii: "a")...UInt8(ascii: "z"):
            while index < text.count, !",]} \n\r\t".utf8.contains(text[index]) { index += 1 }
            take(String(decoding: text[start..<index], as: UTF8.self))
        default:
            break  // a space, a comma, a colon, or the ends of a list
        }
    }
    return open.isEmpty ? objects : []
}
