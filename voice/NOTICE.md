# Whose work the voices are

- **The voices** Ela, Defne, Lale, Mert and Kaan: [Pocket TTS Turkish](https://huggingface.co/wite-tech/pocket-tts-turkish)
  by wite-tech, based on [Pocket TTS](https://huggingface.co/kyutai/pocket-tts) by Kyutai, both CC-BY-4.0. `voices.sh`
  turns the weights into 8 bits and leaves out the part that listens to new voices. **Ema**:
  [EMA Lightning](https://huggingface.co/canberkkkkkk/ema-lightning), Apache-2.0, the same numbers in another file format.
  All six are synthetic and nobody's recording. They may not be presented as a real person's, nor used for
  impersonation or fraud.
- **The network that runs them**: [xn-ptts](https://github.com/gradium-ai/xn-ptts) by Gradium, MIT or Apache-2.0, through
  the [fork](https://github.com/gabrieldemarmiesse/xn-ptts) Kyutai's pocket-tts uses. How it is driven in
  `src/speaker.rs` follows Kyutai's [pocket-tts](https://github.com/kyutai-labs/pocket-tts), MIT. The rules in
  `src/text.rs` come from [pocket-tts-turkish](https://github.com/witetech/pocket-tts-turkish), Apache-2.0, and from
  EMA Lightning's own.
