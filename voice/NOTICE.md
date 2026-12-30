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

## Turkish dictation

TinyASR by Dmytro Karaush and contributors, including the Turkish model, is distributed under
[Apache 2.0](https://github.com/dkaraush/tinyasr/blob/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/LICENSE).
Training data includes [YODAS v3](https://huggingface.co/datasets/espnet/yodas3) (ESPnet, CC BY 3.0).
Voice activity detection uses Silero VAD under the following licence.
MIT License

Copyright (c) 2020-present Silero Team

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.