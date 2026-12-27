# Files made by others

Jellivo's own code is under the [Apache License 2.0](../LICENSE). These files in the repository come from other projects:

| File | What it is | License |
|---|---|---|
| `assistant/heymodel/` | Keyword model that hears "Hey Jellivo": sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01 from [k2-fsa](https://github.com/k2-fsa/sherpa-onnx), int8 version | [Apache 2.0](../LICENSE) |
| `assistant/voiceprint.npz` | Speaker model CAM++ from [3D-Speaker](https://github.com/modelscope/3D-Speaker) (speech_campplus_sv_zh_en_16k-common_advanced). Changed: stored as half-precision numpy arrays | [Apache 2.0](../LICENSE) |
| `crowd` inside `assistant/voiceprint.npz` | Voice numbers computed from 400 speakers of Google's Speech Commands dataset (Pete Warden). No sound is included | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| `web/onest.woff2` | The font Onest | [SIL OFL 1.1](OFL-1.1-Onest.txt) |
