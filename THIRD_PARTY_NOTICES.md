# Third-party notices

Native build revisions are pinned in sources.json.

- [src/qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp) `f7e9ad57e01b2fb6a3f55785d683e09a19cc0153` · MIT License
- [model](https://huggingface.co/SakanaAI/longtail-tts) `3b3882787e4ca1bf8ee3d2768d42c7f34fcd37b2` · Sakana AI LongTail-TTS Non-Commercial License
- [src/qwentts.cpp/ggml](https://github.com/ServeurpersoCom/ggml.git) `9b044a1dabb929ba14444fab3fdff5ddebe067ee` · MIT License
## Local native build notices

### qwentts.cpp

MIT License

Copyright (c) 2023-2026 The omnivoice.cpp authors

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


### qwentts.cpp/ggml

MIT License

Copyright (c) 2023-2026 The ggml authors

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


### longtail-tts

MIT License

Copyright (c) 2026 Sakana AI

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

---

Scope and Exceptions:

1. Except as specified below, all source code, scripts, tests, and documentation
   in this repository are licensed under the MIT License above.
2. The bundled speaker x-vector files (`assets/ref_audio_xvector.safetensors`
   and `assets/ref_audio_xvector_0.6b.safetensors`), as well as the LongTail-TTS
   model weights and built-in `ref_audio` speaker distributed separately on
   Hugging Face, are NOT covered by the MIT License. They are governed by the
   Sakana AI LongTail-TTS Non-Commercial License available at
   https://huggingface.co/SakanaAI/longtail-tts/blob/main/LICENSE
3. Nothing in this MIT License grants any commercial rights to the LongTail-TTS
   model weights, `ref_audio` speaker assets, derivative models, or generated
   audio.
4. Third-party components retain their respective original licenses and terms as
   listed in `THIRD_PARTY_NOTICES.md`.


### yyjson (vendored, MIT)

==============================================================================
 Copyright (c) 2020 YaoYuan <ibireme@gmail.com>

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
 *============================================================================

## Desktop narration

Long-form MP3 export invokes the separately installed LAME command line encoder via standard input and output. No LAME code or binaries are bundled. See the local Homebrew lame installation for its notices.

[LAME](https://lame.sourceforge.io/) is an optional external executable under the LGPL. macOS afconvert is supplied by Apple. Neither encoder is distributed here.

Model use is governed by the [Sakana AI LongTail-TTS Non-Commercial License](https://huggingface.co/SakanaAI/longtail-tts/blob/main/LICENSE). See the model [NOTICE](https://huggingface.co/SakanaAI/longtail-tts/blob/main/NOTICE) for Qwen3-TTS and JVS attribution.
