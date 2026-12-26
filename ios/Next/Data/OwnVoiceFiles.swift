/// The files of the release `turkish-voices-1`, as `voice/voices.sh` prints them (item 4311).
extension VoiceFile {
    static let model: VoiceFile = VoiceFile(
        path: "model.gguf", bytes: 177_252_352, sha256: "252ac3396879bf670ce0137958ad5d265240304fce372687acd4fc36f692e952")
    static let pieces: VoiceFile = VoiceFile(
        path: "pieces.json", bytes: 39_419, sha256: "3f48d223c8a50ec04ad6dddd67769131ce620853721f2aed3d27193cd795e782")
    static let ema: VoiceFile = VoiceFile(
        path: "ema.safetensors", bytes: 34_238_924, sha256: "1a8aa3fc592418e663e4d2163a7e4fce2dd23dd15df5e74c05a54a7bd4032091")

    /// What the shared network remembers of each of its voices.
    static func memory(_ voice: OwnVoice) -> VoiceFile? {
        let (bytes, sha256): (Int, String)
        switch voice {
        case .defne: (bytes, sha256) = (2_507_248, "363ec243a2fcb18a6bd650b6409b199205e32e1b15430ce71f47bed9de35e553")
        case .ela: (bytes, sha256) = (3_047_920, "8d5c5b059841c14cd1ea97199f2d51f60de81f7fd18eb3455bded9722042f888")
        case .lale: (bytes, sha256) = (2_802_160, "22c8074967b9624be7c385fb02eb132005453adbffe652b625696749702bd38d")
        case .mert: (bytes, sha256) = (2_556_400, "4fe337a55f39502e2a3bed6ffc3a8d81e5c3039287f96f53f82550475aeb3076")
        case .kaan: (bytes, sha256) = (3_146_224, "e53d1b0de6cc637bd62e888379a73c23b2e60958eb617980e6b2bda143985219")
        case .ema: return nil
        }
        return VoiceFile(path: "voices/\(voice.rawValue).safetensors", bytes: bytes, sha256: sha256)
    }
}
