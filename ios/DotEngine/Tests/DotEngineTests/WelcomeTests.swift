import Foundation
import Testing

@testable import DotEngine

// Dot's welcome on an empty Dot (item 2185): the pieces and their pauses.

@Test func theGreetingsPiecesAreItsWordsAndJoinedAreTheGreeting() {
    let text: String = "Merhaba! Ben Dot. Mac'inde senin için çalışırım, sen yokken bile. Hadi başlayalım — ne yapmamı istersin?"
    let chunks: [String] = welcomeChunks(text)
    #expect(chunks.joined() == text)
    #expect(Array(chunks.prefix(3)) == ["Merhaba! ", "Ben ", "Dot. "])
    #expect(chunks.count == text.split(separator: " ").count)
    #expect(welcomeChunks("").isEmpty)
}

@Test func theStreamPausesLongerAfterASentenceAndADashThanAfterACommaOrAWord() {
    let chunks: [String] = welcomeChunks("Hi! I work, even away — what?")
    let pauses: [Int] = welcomePauses(chunks)
    #expect(pauses == [320, 45, 140, 45, 45, 320, 320])
    #expect(welcomePauses(welcomeChunks(String(repeating: "word ", count: 20))).reduce(0, +) < 3000)
}
