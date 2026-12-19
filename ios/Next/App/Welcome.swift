import DotEngine
import DotLook
import SwiftUI

// Dot's welcome on an empty Dot (item 2185, the phone's side of item 2184): in Dot's new chat while there is no chat
// at all, the line under Dot's face is a message in Dot's own voice that streams in word by word, written by the app (no
// model is called), once for an empty Dot and at once after that or with Reduce Motion.

/// The welcome's words: Dot's name in them.
func welcomeWords(name: String) -> String {
    String(
        localized: "Hi! I'm \(name). I work for you on your Mac, even while you're away. Let's get started — what would you like me to do?",
        comment: "Welcome of an empty Dot, streamed under its face in a new chat; the argument is what the owner calls Dot")
}

/// The message, streamed into place. The task that streams it ends with the last word, or when the view goes.
struct WelcomeMessage: View {
    let text: String
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @AppStorage(PrefKey.welcomeStreamed) private var streamed: Bool = false
    @State private var shown: String = ""

    var body: some View {
        // The whole text sets the height from the start, so the composer under it does not move as the words come.
        Text(text)
            .hidden()
            .overlay(alignment: .top) { Text(shown).frame(maxWidth: .infinity) }
            .textRole(.body)
            .foregroundStyle(Tone.text)
            .multilineTextAlignment(.center)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(text)
            .accessibilityIdentifier("welcome.message")
            .task(id: text) { await stream() }
    }

    private func stream() async {
        if reduceMotion || streamed {
            shown = text
            return
        }
        streamed = true
        shown = ""
        let chunks: [String] = welcomeChunks(text)
        let pauses: [Int] = welcomePauses(chunks)
        for (chunk, pause) in zip(chunks, pauses) {
            shown += chunk
            do {
                try await Task.sleep(for: .milliseconds(pause))
            } catch {
                // The view went: what is left is written at once, should it come back drawn from this state.
                shown = text
                return
            }
        }
    }
}
