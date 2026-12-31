# VOSA

One window for local AI on a Windows PC: chat, code, pictures, video, music, 3D, voice calls and chess. Everything runs on your own graphics card. No account, no cloud, no telemetry.

VOSA lives in one folder on a portable SSD. It leaves nothing behind on the PC it runs on (one of its tests compares the PC before and after), and when the window closes, everything it started ends too.

![A chat with a table and a chart in the answer](docs/chat.png)

## What it does

- **Chat** with live parts in the answer: charts, calculators, quizzes, checklists, timelines, chess boards.
- **Code** in a real folder: it plans, edits, runs the tests, checks its own work against your request and shows every change. Each answer can be undone.
- **Auto** picks the model for each message and learns from your ratings, on your PC only.
- **Permissions** decide what it may do alone. Commands run in a sandbox that cannot write outside the project folder.
- **Pictures, video, music, 3D** through ComfyUI, with a small film studio: shots, camera moves, one film at the end.
- **Voice calls** with an answer in 2 to 4 seconds, while a bigger model works in the background.
- **Jarvis**, an orb in the corner of the monitor you pick: say "Hey Jarvis", he greets you and listens, and he opens and moves windows, reads what a window shows, fills in forms, does sums in the calculator, sets timers and answers questions. He has a pointer of his own, so your mouse stays yours, he works behind a game without taking it out of front, and he asks before he sends anything. He lets you pause to think in the middle of a sentence, and after an answer he listens on for a minute, so you can talk on without his name; his colour shows whether he waits, hears you or works. The orb behaves like something alive: it breathes, blinks, looks at the mouse when it comes near and straight at you when you call him, and while he works a frame closes around each control he presses, with a few words that say what he does. "Bye" ends the talk, "Thank you for today", in whatever words you say it, switches him off, and a switch at the top of the window brings him back.
- **Skills, plugins, helpers**: tested instructions and small programs the model takes when a task fits. Eight skills and two plugins come with it. Your setup from Claude Code comes over with one button: skills, commands, sub-agents, plugins, local tool servers and your CLAUDE.md; from this PC, a folder or a GitHub repository. You choose from a list, passwords go into the encrypted vault, and foreign programs wait for your yes.
- **Night jobs** that run while you sleep and leave a report.
- **Web search** through your own SearXNG, a built-in browser, desktop control, and connectors for Google, Discord, Spotify and GitHub.
- **118 chess variants** against an engine or the language models.

![Code mode: the agent wrote two files and ran the tests](docs/code.png)

![A picture made in the chat: which model, the steps, the result](docs/image.png)

## How good is the coding part?

Measured in December 2026 on one PC (RTX 3060 with 12 GB, 32 GB RAM). Every tool had the same local model (Qwen4 35B-A3B in 3 bits), the same engine and 128K of memory. Six features in real open source projects (tasks from [DeepSWE](https://github.com/datacurve-ai/deep-swe)), judged by hidden tests, one run each:

| Tool | Whole features | Mean score | Time per feature |
|---|---|---|---|
| **VOSA** | 3 of 6 | 87% | 20 min |
| Kimi Code | 3 of 6 | 87% | 27 min |
| goose | 0 of 6 | 87% | 19 min |
| Oppi | 2 of 6 | 81% | 25 min |
| Pi | 1 of 6 | 72% | 27 min |
| OpenHands | 1 of 6 | 31% | 37 min |

What to keep in mind:

- Six jobs in one run are few. A gap of a few points means nothing.
- VOSA had an advantage: its first version reached 70% here, because it stopped itself after 60 steps. That limit was raised, and the table shows the second version. The other tools ran as they come, with a limit of 40 minutes per job.
- Two results of Pi and goose count from a second run, after my first setup had cut their answers short.
- OpenCode and Qwen Code were tried too. They ran out of time or of answer length in my setup, so they are not ranked.
- The six were chosen because their tests run on Windows.

## Try it

See [SETUP.md](SETUP.md). It is not a one-click installer: the programs and models it needs are about 60 GB and come from their own makers.

## How it is built

- `window/` a small C# window around WebView2, `ui/` plain JavaScript without a framework, `server/` Python with aiohttp and SQLite.
- Language models run in [llama.cpp](https://github.com/ggml-org/llama.cpp), pictures and video in [ComfyUI](https://github.com/comfyanonymous/ComfyUI), hearing in [whisper.cpp](https://github.com/ggml-org/whisper.cpp).
- `starter/` the skills and plugins that come with VOSA; your own go to `skills/`, `plugins/` and `helpers/`, which git leaves alone.
- `tests/` starts the real program and uses it like a person: about 120 tests, half of them with real models.

It was written with [Claude Code](https://claude.com/claude-code) in December 2026.

## Limits

- Windows 10 or 11 only. A card with 12 GB is what it was made for; with 4 to 8 GB it takes smaller steps and is slower.
- Small models make mistakes. VOSA checks a lot, but read what it changes.
- Desktop control and connectors act for you: use the permission mode "Manual" until you trust it.

## Licence

MIT-NC: the MIT licence for non-commercial use, see [LICENSE](LICENSE). Use it, change it, pass it on, and keep the name in it. Selling it or offering it as a paid service needs a separate permission. Because of that limit it is "source available", not open source in the strict sense.

The licence covers VOSA's own code only. The programs, libraries and models it works with are not part of this repository; you get them from their makers, under their own licences. Two of the libraries are under the GPL-3.0: `pyffish` (the rules of the chess variants) and eSpeak NG (which `kokoro-onnx` uses to read text aloud).
