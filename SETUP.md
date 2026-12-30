# Setting up VOSA

VOSA expects one parent folder (here `AI`) with its own folder and the models beside it. Any drive works, no path is fixed.

```
AI\
  VOSA\            this repository
    bin\           programs, see below
  Models\LLM\      language models (GGUF)
  ComfyUI\         ComfyUI_windows_portable, for pictures, video, music and 3D
  Output\          what VOSA makes
```

## 1. Programs in `bin\`

Nothing here is part of this repository. Get each one from its maker and unpack it into the folder.

| Folder | What | Needed for |
|---|---|---|
| `python` | [Python 3.12](https://github.com/astral-sh/python-build-standalone) (standalone build) with the packages of `requirements.txt` | everything |
| `webview2` | WebView2 SDK, three DLLs; `tools\fetch_nuget.py Microsoft.Web.WebView2` | the window |
| `llama-cuda13`, `cudart13` | [llama.cpp](https://github.com/ggml-org/llama.cpp/releases) for Windows and its CUDA files; or `llama-cuda12`, `llama-vulkan`, `llama-cpu` | language models |
| `git`, `node`, `rg` | [Git portable](https://git-scm.com), [Node.js](https://nodejs.org), [ripgrep](https://github.com/BurntSushi/ripgrep) | Code mode |
| `whisper`, `kokoro`, `piper` | [whisper.cpp](https://github.com/ggml-org/whisper.cpp), [Kokoro](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX), [Piper](https://github.com/rhasspy/piper) voices | hearing and speaking |
| `wake` | `hey_jarvis.onnx` from [LiveKit WakeWord](https://github.com/livekit/livekit-wakeword/releases) 2.2.0 (7 MB) | Jarvis hears his name; he also needs `whisper` and `kokoro` |
| `chess` | [Fairy-Stockfish](https://github.com/fairy-stockfish/Fairy-Stockfish) | the chess engine |
| `dev` | portable compilers and checkers; `python tools\dev-tools.py list` shows them | more languages in Code mode |
| `blender` | [Blender](https://www.blender.org) | 3D scenes |

Only the first three are needed to start. What is missing is left out of the window or named when you ask for it.

## 2. Models

Put each language model into its own folder in `Models\LLM`. `server\catalog.py` lists the ones VOSA knows, with folder and file name; any other GGUF appears by itself as "Added by you". The everyday model is [Qwen4 35B-A3B in 3 bits](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF) (27 GB). With 12 GB of graphics memory and 32 GB of RAM it writes 30 to 50 tokens per second. For calls, for the safety check and on small PCs VOSA takes a small model, [Gemma 4 E4B](https://huggingface.co/google/gemma-4-E4B-it-qat-q4_0-gguf) (6 GB).

## 3. The window

```
bin\python\python.exe -I tools\build-window.py
```

builds `VOSA.exe` with the C# compiler that is part of Windows. Then start `VOSA.exe`.

## 4. Check it

```
vosa.cmd test quick
```

runs the most important tests; `vosa.cmd test` runs all of them (about 3 hours).
