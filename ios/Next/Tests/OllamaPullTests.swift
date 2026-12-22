import DotEngine
import XCTest

@testable import DotNext

/// Item 2203: the Mac's Ollama stays in every model list while its server answers, as the web's `ollamarules.js` keeps
/// it: with no chat model it says so, the models the configuration names that it lacks come with a Pull, and the pull
/// sheet's name and progress read as the web's.
final class OllamaPullTests: XCTestCase {
    private func listed(_ json: String) throws -> [ProviderModels] {
        try JSONDecoder().decode([ProviderModels].self, from: Data(json.utf8))
    }

    /// What the owner's Mac answered on 2026-11-29: the embedding model alone, which the daemon leaves out of the chat models.
    private let emptyOllama: String = #"""
        [{"provider":"openai","models":[{"ref":"openai:gpt-5.5","label":"GPT-5.5","efforts":[],"tools":true}],"error":null},
         {"provider":"ollama","models":[],"error":null,"problem":null,"retired":[],"pull":true,"missing":["gemma4:cloud","bonsai-2:9b"]}]
        """#

    func testAnOllamaWithNoChatModelIsShownWithWhatItLacks() throws {
        let providers: [ProviderModels] = try listed(emptyOllama)
        XCTAssertEqual(ollamaPullSection(providers), OllamaPullSection(noChatModel: true, missing: ["gemma4:cloud", "bonsai-2:9b"]))
        let kept: [ProviderModels] = modelCandidates(providers)
        XCTAssertEqual(kept.map(\.provider), ["openai", "ollama"], "the Ollama stays though it offers no model")
        XCTAssertEqual(ollamaPullSection(kept), ollamaPullSection(providers), "a picker's candidates keep its Pull")
        XCTAssertTrue(modelGroups(kept, use: .tools, marks: ModelMarks(favourites: [], hidden: []), defaultRef: nil, chosenRef: nil, showsHidden: false, query: "", filter: .all)
            .allSatisfy { $0.provider != "ollama" }, "no empty group: the Pull card says it instead")
    }

    func testAnOllamaWithAModelThatUsesActionsHasAChatModel() throws {
        let providers: [ProviderModels] = try listed(#"""
            [{"provider":"ollama","models":[{"ref":"ollama:qwen3:8b","label":"qwen3:8b","efforts":[],"tools":true}],"error":null,"pull":true,"missing":[]}]
            """#)
        XCTAssertEqual(ollamaPullSection(providers), OllamaPullSection(noChatModel: false, missing: []))
        let part: [ProviderModels] = try listed(#"""
            [{"provider":"ollama","models":[{"ref":"ollama:qwen3:8b","label":"qwen3:8b","efforts":[],"tools":true}],"error":"one is broken","pull":true,"missing":[]}]
            """#)
        XCTAssertEqual(ollamaPullSection(part), ollamaPullSection(providers), "a model that cannot be read leaves the Pull")
    }

    func testAnOllamaThatDidNotAnswerOrAnOlderDaemonShowsNoPull() throws {
        XCTAssertNil(ollamaPullSection(try listed(#"[{"provider":"ollama","models":[],"error":"connection refused","pull":false,"missing":[]}]"#)))
        XCTAssertNil(ollamaPullSection(try listed(#"[{"provider":"ollama","models":[],"error":null}]"#)), "an older daemon says nothing of a pull")
        XCTAssertEqual(modelCandidates(try listed(#"[{"provider":"ollama","models":[],"error":null}]"#)), [])
    }

    func testThePullSheetOffersTheMissingModelsFirstAndReadsTheNameAndProgressAsTheWeb() {
        XCTAssertEqual(ollamaPullSuggestions(["bonsai-2:9b", "gemma4:cloud"]), ["bonsai-2:9b", "gemma4:cloud", "qwen3:8b", "gpt-oss:20b"])
        XCTAssertEqual(ollamaPullName("  ollama:qwen3:8b "), "qwen3:8b")
        XCTAssertEqual(ollamaPullName("jaahas/qwen3.5-uncensored:9b"), "jaahas/qwen3.5-uncensored:9b")
        XCTAssertEqual(ollamaPullFraction(OllamaPull(model: "m", status: "pulling a1", completed: 250, total: 1000, error: nil, done: false)), 0.25)
        XCTAssertNil(ollamaPullFraction(OllamaPull(model: "m", status: "pulling manifest", completed: 0, total: 0, error: nil, done: false)))
    }
}
